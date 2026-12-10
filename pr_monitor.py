"""Read-only public PR monitor. No PR code is checked out or executed."""
import ast, datetime, json, os, re, sys, time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

API='https://api.github.com/graphql'
REPO='repository(owner:"vllm-project",name:"vllm-ascend")'
PREFIX='vllm_ascend/ops/triton/'
PAGE='pageInfo{hasNextPage endCursor}'
USER='shyra1n'
def query(q):
    for attempt in range(4):
        try:
            req=Request(API,data=json.dumps({'query':q}).encode(),headers={'Authorization':'Bearer '+os.environ['GH_TOKEN'],'Content-Type':'application/json','User-Agent':'triton-dashboard'})
            with urlopen(req,timeout=100) as r: obj=json.load(r)
            if obj.get('errors'): raise RuntimeError(str(obj['errors'])[:500])
            return obj['data']
        except Exception:
            if attempt==3: raise
            time.sleep(2**attempt)
def arg(cursor):
    return ',after:'+json.dumps(cursor) if cursor else ''
def walk(conn,more):
    while True:
        yield from conn['nodes']
        p=conn['pageInfo']
        if not p['hasNextPage']:break
        conn=more(p['endCursor'])
def read_pr(n,field):
    return query('{'+REPO+'{pullRequest(number:'+str(n)+'){'+field+'}}}')['repository']['pullRequest']
def files(c=None):
    return 'files(first:80'+arg(c)+'){nodes{path} '+PAGE+'}'
def open_prs(file_cache):
    items=[]; c=None
    while True:
        result=query('{'+REPO+'{pullRequests(states:OPEN,first:100,orderBy:{field:CREATED_AT,direction:ASC}'+arg(c)+'){nodes{number title author{login} isDraft headRefOid baseRefOid baseRefName updatedAt} '+PAGE+'}}}')['repository']['pullRequests']
        items.extend(result['nodes'])
        if not result['pageInfo']['hasNextPage']:break
        c=result['pageInfo']['endCursor']
    def key(p):return str(p['number'])+'-'+p['headRefOid']+'-'+p['baseRefOid']
    missing=[p for p in items if key(p) not in file_cache]
    for start in range(0,len(missing),40):
        chunk=missing[start:start+40]
        data=query('{'+REPO+'{'+ ' '.join('p'+str(p['number'])+':pullRequest(number:'+str(p['number'])+'){'+files()+'}' for p in chunk)+'}}')['repository']
        for p in chunk:
            file_cache[key(p)]=[x['path'] for x in walk(data['p'+str(p['number'])]['files'],lambda c:read_pr(p['number'],files(c))['files'])]
    for p in items:p['paths']=file_cache[key(p)]
    live={key(p) for p in items}
    for k in list(file_cache):
        if k not in live:del file_cache[k]
    return items

def owner_rules(text):
    result=[]
    for line in text.splitlines():
        vals=line.split('#',1)[0].split()
        if not vals:continue
        pat=vals[0].rstrip('/')
        rx=re.escape(pat.lstrip('/')).replace(r'\*\*/','(?:.*/)?').replace(r'\*\*','.*').replace(r'\*','[^/]*').replace(r'\?','[^/]')
        result.append((re.compile(('^' if '/' in pat else r'(?:^|/)')+rx+r'(?:/|$)'),vals[1:]))
    return result[::-1]
def owners(paths,rules):
    groups={}
    for path in paths:
        for pat,names in rules:
            if pat.search(path):
                if names:groups.setdefault(tuple(names),[]).append(path)
                break
    return groups

def has_jit(source):
    if 'jit' not in source:return False
    tree=ast.parse(source)
    aliases={}
    for n in ast.walk(tree):
        if isinstance(n,ast.Import):
            aliases.update({a.asname or a.name:a.name for a in n.names})
        elif isinstance(n,ast.ImportFrom):
            aliases.update({a.asname or a.name:f'{n.module}.{a.name}' for a in n.names})
    for n in ast.walk(tree):
        if not isinstance(n,ast.FunctionDef):continue
        for dec in n.decorator_list:
            name=ast.unparse(dec.func if isinstance(dec,ast.Call) else dec)
            head,dot,tail=name.partition('.')
            if re.search(r'(?:^|\.)triton(?:\.runtime(?:\.jit)?)?\.jit$',aliases.get(head,head)+dot+tail):return True
    return False

def check_heads(prs,known,cache):
    pending={};active=set()
    for p in prs:
        p['matches']=sorted(f for f in p['paths'] if f.endswith('.py') and (f.startswith(PREFIX) or f in known))
        p['_blobs']=[]
        for f in p['paths']:
            if f in p['matches'] or not(f.startswith('vllm_ascend/') and f.endswith('.py')):continue
            expr=p['headRefOid']+':'+f
            active.add(expr);p['_blobs'].append((expr,f))
            if expr not in cache:pending[expr]=p['headRefOid']
    for k in list(cache):
        if k not in active:del cache[k]
    # Complete all remaining heads when quota allows. Preserve progress by immutable SHA/path.
    items=list(reversed(pending));deadline=time.monotonic()+1200
    for start in range(0,len(items),36):
        chunk=items[start:start+36];heads=set(pending[k] for k in chunk)
        fields=' '.join('f'+str(i)+':object(expression:'+json.dumps(k)+'){... on Blob{text isTruncated}}' for i,k in enumerate(chunk))
        commits=' '.join('h'+h+':object(oid:'+json.dumps(h)+'){oid}' for h in heads)
        try:data=query('{rateLimit{remaining} '+REPO+'{'+fields+' '+commits+'}}')
        except (RuntimeError,HTTPError,OSError) as exc:
            print('Source-query incomplete; preserving prior classifications:',str(exc)[:160],flush=True)
            break
        for i,k in enumerate(chunk):
            obj=data['repository']['f'+str(i)]
            if not data['repository']['h'+pending[k]]:continue
            if obj is None:cache[k]=False;continue  # path absent at verified head (deleted)
            if obj.get('isTruncated') or obj.get('text') is None:continue
            try:cache[k]=has_jit(obj['text'])
            except (ValueError,SyntaxError):continue
        if data['rateLimit']['remaining']<300 or time.monotonic()>deadline:break
    missing=0
    for p in prs:
        blobs=p.pop('_blobs');missing+=any(k not in cache for k,_ in blobs)
        p['matches']=sorted(set(p['matches'])|{f for k,f in blobs if cache.get(k)})
    return missing
def field(name,fields,count=60,c=None):
    return f'{name}(first:{count}{arg(c)})'+'{nodes{'+fields+'} '+PAGE+'}'
CMT='author{login} bodyText url createdAt'
COMMENTS=lambda c=None:field('comments',CMT,30,c)
THREADS=lambda c=None:field('reviewThreads','id isResolved '+COMMENTS(),35,c)
REV=lambda c=None:field('reviews','author{login} state submittedAt url bodyText',50,c)
REQ=lambda c=None:field('reviewRequests','requestedReviewer{... on User{login} ... on Team{slug organization{login}}}',50,c)
def details(p,x,rules):
    n=p['number']
    def allof(key,fn):
        return walk(x[key],lambda c:read_pr(n,fn(c))[key])
    reviews=list(allof('reviews',REV))
    approvals={};mine=[]
    for r in reviews:
        who=(r.get('author') or {}).get('login','').lower()
        if r['state'] in ('APPROVED','CHANGES_REQUESTED','DISMISSED'):approvals[who]=r['state']
        if who==USER:mine.append({'state':r['state'],'text':r['bodyText'],'url':r['url']})
    threads=[]
    for t in allof('reviewThreads',THREADS):
        comments=list(walk(t['comments'],lambda c:query('{node(id:'+json.dumps(t['id'])+'){... on PullRequestReviewThread{'+COMMENTS(c)+'}}}')['node']['comments']))
        if any((i.get('author') or {}).get('login','').lower()==USER for i in comments):
            threads.append(dict(resolved=t['isResolved'],comments=[dict(user=(a.get('author') or {}).get('login','unknown'),text=a['bodyText'],url=a['url']) for a in comments]))
    requests=[]
    for entry in allof('reviewRequests',REQ):
        v=entry.get('requestedReviewer') or {}
        if 'login' in v:requests.append('@'+v['login'])
        elif 'slug' in v:requests.append('@'+v['organization']['login']+'/'+v['slug'])
    roll=(x['commits']['nodes'] or [{}])[-1].get('commit',{}).get('statusCheckRollup') or {}
    author=(p.get('author') or {}).get('login','').lower()
    p.update(ci=roll.get('state','UNKNOWN'),review=x['reviewDecision'],reviewed=any(r['state'] not in ('PENDING','DISMISSED') for r in reviews),requested=requests,myReviews=mine,threads=threads,ownerGroups=[dict(anyOf=g,files=paths,candidates=[i for i in g if i.lstrip('@').lower()!=author],approved=any(approvals.get(i.lstrip('@').lower())=='APPROVED' for i in g)) for g,paths in owners(p['paths'],rules).items()])
def main(out):
    inv=json.loads((out/'inventory.json').read_text('utf8'));known={r['path'] for r in inv['rows']}
    cache=Path('pr-cache.json')
    prior=json.loads(cache.read_text()) if cache.exists() else {}
    file_cache=prior.pop('_files',{});prs=open_prs(file_cache);print('open',len(prs),flush=True)
    blobs=prior.get('_blobs',{})
    pending=check_heads(prs,known,blobs)
    cache.write_text(json.dumps({'_files':file_cache,'_blobs':blobs}))
    selected=[p for p in prs if p['matches']]
    print('candidates',len(selected),'pending extra checks',pending,flush=True)
    rulesets={}
    bases=sorted({p['baseRefOid'] for p in selected})
    # Many historical PR base commits share identical CODEOWNERS content.
    parsed={}
    for i in range(0,len(bases),16):
        chunk=bases[i:i+16]
        data=query('{'+REPO+'{'+ ' '.join('b'+b+':object(expression:'+json.dumps(b+':.github/CODEOWNERS')+'){... on Blob{oid text}}' for b in chunk)+'}}')['repository']
        for base in chunk:
            blob=data['b'+base] or {}
            if blob.get('oid') not in parsed:parsed[blob.get('oid')]=owner_rules(blob.get('text') or '')
            rulesets[base]=parsed[blob.get('oid')]
    for i in range(0,len(selected),8):
        batch=selected[i:i+8]
        facets='reviewDecision '+REQ()+' '+REV()+' '+THREADS()+' commits(last:1){nodes{commit{statusCheckRollup{state}}}}'
        data=query('{'+REPO+'{'+ ' '.join('p'+str(p['number'])+':pullRequest(number:'+str(p['number'])+'){state headRefOid '+facets+'}' for p in batch)+'}}')['repository']
        for p in batch:
            x=data['p'+str(p['number'])]
            if x['state']!='OPEN' or x['headRefOid']!=p['headRefOid']:p['skip']=True;continue
            details(p,x,rulesets[p['baseRefOid']]);p.pop('paths')
    result=dict(time=datetime.datetime.now(datetime.timezone.utc).isoformat(),openCount=len(prs),pending=pending,rows=[p for p in selected if not p.get('skip')])
    (out/'prs.json').write_text(json.dumps(result,ensure_ascii=False),encoding='utf8')
if __name__=='__main__':main(Path(sys.argv[1]))
