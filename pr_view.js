const PRROOT='https://github.com/vllm-project/vllm-ascend';
let prsByPath=null;
function relatedPRs(body,path){
  const container=add(body,'div','');add(container,'h4','修改同一实现文件的开放 PR');
  function paint(){
    while(container.children.length>1)container.lastChild.remove();
    if(!prsByPath){add(container,'p','PR 快照尚未读取');return}
    const group=prsByPath.get(path)||[];
    if(!group.length)add(container,'p','当前快照未匹配到 PR');
    for(const p of group){const a=add(container,'a','#'+p.number+' · '+(p.isDraft?'Draft':'Open')+' · '+p.title);a.href=PRROOT+'/pull/'+p.number;a.target='_blank';add(container,'br','')}
  }
  paint();container.className='related-prs';container.repaint=paint;
}
async function loadPR(){
  const area=el('prwatch'),summary=el('prsummary'),rows=el('prrows'),prefix='vllm_ascend/ops/triton/';
  const link=(parent,label,href)=>{let a=add(parent,'a',label);a.href=href;a.target='_blank';a.rel='noopener';return a};
  try{
    const response=await fetch('prs.json',{cache:'no-cache'});if(!response.ok)throw Error(response.status);
    const data=await response.json();const q=el('prq'),filter=el('prfilter'),limit=30;let page=0;
    const ci=p=>({SUCCESS:'CI pass',ERROR:'CI failed',FAILURE:'CI failed',PENDING:'CI run',EXPECTED:'CI 等待'})[p.ci]||'CI 未报告';
    const flags=p=>[p.isDraft?'Draft':'Open',ci(p),p.reviewed?'Reviewed':'未检视',...(p.matches.some(f=>!f.startsWith(prefix))?['路径不合规']:[]),...(p.threads.length||p.myReviews.length?['我的检视']:[]),...(p.threads.some(t=>!t.resolved&&t.comments.at(-1)?.user.toLowerCase()==='shyra1n')?['等待他人回复']:[]),...(p.threads.some(t=>!t.resolved&&t.comments.at(-1)?.user.toLowerCase()!=='shyra1n')?['已有回复待看']:[]),...(p.threads.some(t=>!t.resolved)?['我的未解决线程']:[])];
    const sorted=data.rows.sort((a,b)=>b.updatedAt.localeCompare(a.updatedAt));
    prsByPath=new Map();for(const p of sorted)for(const f of p.matches){if(!prsByPath.has(f))prsByPath.set(f,[]);prsByPath.get(f).push(p)}
    for(const box of document.querySelectorAll('.related-prs'))box.repaint();
    el('refreshPR').onclick=loadPR;summary.textContent='采集于 '+data.time+' · 扫描 '+data.openCount+' 个开放 PR · '+sorted.length+' 个 Triton 候选 · '+data.pending+' 个 PR 尚待补查目录外改动。';
    function renderPR(){
      rows.replaceChildren();const results=sorted.filter(p=>(!filter.value||flags(p).includes(filter.value))&&(p.number+' '+p.title+' '+p.matches.join(' ')+' '+p.requested.join(' ')).toLowerCase().includes(q.value.trim().toLowerCase()));
      page=Math.max(0,Math.min(page,Math.ceil(results.length/limit)-1));
      el('prpage').textContent=results.length+' 个匹配 · '+(page+1)+' / '+Math.max(1,Math.ceil(results.length/limit));
      el('prevpr').disabled=!page;el('nextpr').disabled=(page+1)*limit>=results.length;
      for(const p of results.slice(page*limit,(page+1)*limit)){
        let box=add(rows,'article','');link(box,'#'+p.number+' '+p.title,PRROOT+'/pull/'+p.number);
        add(box,'p',flags(p).join(' · ')+'　|　'+(p.review||'无整体检视结论'));
        let de=add(box,'details','');add(de,'summary','实现文件 '+p.matches.length+' · Owner 与检视记录');de.ontoggle=()=>{
          if(!de.open||de.children.length>1)return;
          for(const path of p.matches){link(de,(path.startsWith(prefix)?'规范目录 · ':'目录外 · ')+path,PRROOT+'/pull/'+p.number+'/files');add(de,'br','')}
          link(de,'查看当前提交的 CI 检查',PRROOT+'/pull/'+p.number+'/checks');add(de,'br','');link(de,'查看 base 版本的 CODEOWNERS',PRROOT+'/blob/'+p.baseRefOid+'/.github/CODEOWNERS');add(de,'h4','GitHub 待检视请求');add(de,'p',p.requested.join('、')||'未列出待检视人');
          add(de,'h4','按 PR 改动路径匹配的 CODEOWNERS');for(const g of p.ownerGroups){const group=add(de,'details','');add(group,'summary',(g.approved?'已见成员批准':'未见成员批准')+' · '+(g.candidates||g.anyOf).join(' / '));for(const path of g.files||[])add(group,'pre',path)}
          if(!p.ownerGroups.length)add(de,'p','未识别匹配组');
          add(de,'h4','ShyRa1n 的公开检视与线程回复');for(const r of p.myReviews){link(de,r.state,r.url);if(r.text)add(de,'pre',r.text)}
          for(const t of p.threads){add(de,'strong',t.resolved?'已解决线程':'未解决线程');for(const c of t.comments){link(de,c.user,c.url);add(de,'pre',c.text)}}
          if(!p.myReviews.length&&!p.threads.length)add(de,'p','未发现该账号的检视记录');
        }
      }
    }
    q.oninput=filter.onchange=()=>{page=0;renderPR()};el('prevpr').onclick=()=>{page--;renderPR()};el('nextpr').onclick=()=>{page++;renderPR()};renderPR();
  }catch(e){summary.textContent='PR 数据暂不可用 · '+e.message}
}
document.addEventListener('DOMContentLoaded',loadPR);

// Refresh only while idle. Preserve an open review thread or active search.
setInterval(()=>{if(!document.hidden&&!document.querySelector('#prrows details[open]')&&!el('prq').value&&!el('prfilter').value&&!el('prwatch').contains(document.activeElement))loadPR()},600000);
