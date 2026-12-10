"""Read-only public PR monitor. No PR code is checked out or executed."""
import concurrent.futures, datetime, hashlib, json, os, re, sys, time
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
def open_prs():
    c=None
    while True:
        result=query('{'+REPO+'{pullRequests(states:OPEN,first:50,orderBy:{field:CREATED_AT,direction:ASC}'+arg(c)+'){nodes{number title isDraft headRefOid baseRefOid baseRefName updatedAt '+files()+'} '+PAGE+'}}}')['repository']['pullRequests']
        for p in result['nodes']:
            p['paths']=[x['path'] for x in walk(p.pop('files'),lambda cursor:read_pr(p['number'],files(cursor))['files'])]
            yield p
        if not result['pageInfo']['hasNextPage']:break
        c=result['pageInfo']['endCursor']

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
    groups=set()
    for path in paths:
        for pat,names in rules:
            if pat.search(path):
                if names:groups.add(tuple(names))
                break
    return sorted(groups)

def extra(p):
    # Read only public diff bytes, never execute fork content. Search added JIT definitions.
    u='https://github.com/vllm-project/vllm-ascend/pull/'+str(p['number'])+'.diff'
    with urlopen(Request(u,headers={'User-Agent':'triton-dashboard'}),timeout=20) as r:b=r.read(10000001)
    if len(b)>10000000:raise ValueError('diff size')
    s=b.decode('utf8','replace')
    if not s.startswith('diff --git '):raise ValueError('diff unavailable')
    hit=set();path=''
    for line in s.splitlines():
        if line.startswith('+++ '):path=line[6:] if line.startswith('+++ b/') else ''
        if path.startswith('vllm_ascend/') and path.endswith('.py') and re.match(r'^\+\s*@(?:[\w.]+\.)?jit\b',line):
            hit.add(path)
    return sorted(hit)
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
    p.update(ci=roll.get('state','UNKNOWN'),review=x['reviewDecision'],reviewed=any(r['state'] not in ('PENDING','DISMISSED') for r in reviews),requested=requests,myReviews=mine,threads=threads,ownerGroups=[dict(anyOf=g,approved=any(approvals.get(i.lstrip('@').lower())=='APPROVED' for i in g)) for g in owners(p['paths'],rules)])
def main(out):
    inv=json.loads((out/'inventory.json').read_text('utf8'));known={r['path'] for r in inv['rows']}
    prs=list(open_prs());print('open',len(prs),flush=True)
    cache=Path('pr-cache.json')
    prior=json.loads(cache.read_text()) if cache.exists() else {}
    nextcache={};work=[]
    for p in prs:
        p['matches']=sorted(f for f in p['paths'] if f.endswith('.py') and (f.startswith(PREFIX) or f in known))
        key=str(p['number'])+'-'+p['headRefOid']+'-'+p['baseRefName']
        p['_key']=key
        if key in prior:nextcache[key]=prior[key]
        elif any(f.startswith('vllm_ascend/') and f.endswith('.py') and f not in p['matches'] for f in p['paths']):work.append(p)
    # Incrementally inspect unknown paths; path matches and metadata are refreshed every run.
    work.sort(key=lambda p:p['updatedAt'],reverse=True)
    def inspect_one(p):
        try:return p['_key'],extra(p)
        except Exception:return p['_key'],None
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        for key,hits in pool.map(inspect_one,work[:200]):
            if hits is not None:nextcache[key]=hits
    cache.write_text(json.dumps(nextcache))
    pending=sum(p['_key'] not in nextcache for p in work)
    selected=[]
    for p in prs:
        p['matches']=sorted(set(p['matches'])|set(nextcache.get(p.pop('_key'),[])))
        if p['matches']:selected.append(p)
    print('candidates',len(selected),'pending extra checks',pending,flush=True)
    rulesets={}
    for p in selected:
        base=p['baseRefOid']
        if base not in rulesets:
            data=query('{'+REPO+'{object(expression:'+json.dumps(base+':.github/CODEOWNERS')+'){... on Blob{text}}}}')
            rulesets[base]=owner_rules((data['repository']['object'] or {}).get('text') or '')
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
