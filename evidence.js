function byTestFile(cases) {
  const files = new Map();
  for (const entry of cases) {
    if (!files.has(entry.file)) files.set(entry.file, new Map());
    files.get(entry.file).set(entry.case, entry);
  }
  return [...files].sort(([a], [b]) => a.localeCompare(b));
}

const wide = matchMedia('(min-width: 1500px)');
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
let trigger, closeTimer;
function clearEvidence(){
  clearTimeout(closeTimer);
  const dlg=document.querySelector('#drawer');
  if(dlg.open) dlg.close();
  dlg.classList.remove('closing');
  if(trigger){trigger.setAttribute('aria-expanded','false');trigger.closest('tr')?.classList.remove('selected-row');trigger=null}
  document.querySelector('.panel-content')?.remove();
}
function dismiss(){
  const button=trigger,dlg=document.querySelector('#drawer');
  const finish=()=>{clearEvidence();if(button?.isConnected)button.focus({preventScroll:true})};
  if(dlg.open&&!reduced.matches){dlg.classList.add('closing');clearTimeout(closeTimer);closeTimer=setTimeout(finish,160)}
  else finish();
}
wide.addEventListener('change',clearEvidence);
document.addEventListener('DOMContentLoaded',()=>{
  const dlg=document.querySelector('#drawer');
  dlg.oncancel=e=>{e.preventDefault();dismiss()};
  dlg.onclick=e=>{if(e.target===dlg && e.clientX<dlg.getBoundingClientRect().left)dismiss()};
});
function renderEvidence(cell,row){
  const suites=[['CPU UT',byTestFile(row.ut)],['NPU E2E',byTestFile(row.e2e)]];
  const btn=add(cell,'button',suites.map(([name,files])=>name.replace('CPU ','').replace('NPU ','')+' '+files.length).join(' · ')+' 个文件');
  btn.className='inspect';btn.setAttribute('aria-expanded','false');
  btn.onclick=()=>{
    if(trigger===btn){dismiss();return}
    clearEvidence();trigger=btn;btn.setAttribute('aria-expanded','true');btn.closest('tr').classList.add('selected-row');
    const host=el(wide.matches?'dock':'drawer'),panel=add(host,'div','');panel.className='panel-content';
    const head=add(panel,'div','');head.className='panel-head';add(head,'strong',row.name);
    const close=add(head,'button','关闭');close.onclick=dismiss;
    const body=add(panel,'div','');body.className='panel-body';
    add(body,'h4','生产调用状态 · '+row.usage.status);
    add(body,'p',row.usage.reason);
    const revision=row.usage.revision||d.commit;
    for(const [file,line] of row.usage.evidence){
      const link=add(body,'a',file+' #L'+line+' · '+revision.slice(0,8));
      link.href='https://github.com/vllm-project/vllm-ascend/blob/'+revision+'/'+file+'#L'+line;
      link.target='_blank';add(body,'br','')
    }
    add(body,'h4','生产调用链 · 静态分析');
    add(body,'p',row.path.startsWith('vllm_ascend/ops/triton/')?'实现路径符合规范':'实现路径不符合规范');
    for(const [file,line] of row.launch){const link=add(body,'a','启动或绑定 · '+file+' #L'+line);link.href='https://github.com/vllm-project/vllm-ascend/blob/'+d.commit+'/'+file+'#L'+line;link.target='_blank';add(body,'br','')}
    add(body,'p','每条链从上层调用者读到 kernel。显示静态可解析的代表路径，最多 10 个节点。');
    for(const path of row.callers||[]){const line=add(body,'pre','');for(const [i,node] of path.entries()){if(i)add(line,'span',' → ');const loc=d.audit.definitions?.[node];if(!loc){add(line,'span',node);continue}const a=add(line,'a',node);a.href='https://github.com/vllm-project/vllm-ascend/blob/'+d.commit+'/'+loc[0]+'#L'+loc[1];a.target='_blank'}}
    if(!row.callers?.length)add(body,'p','未解析到生产上层调用者');
    relatedPRs(body,row.path);
    for(const [suite,files] of suites){
      add(body,'h4',suite+' · '+files.length+' 个文件');
      for(const [path,cases] of files){
        const button=add(body,'button',path+'　·　'+cases.size+' 个关联用例');button.className='file-toggle';button.setAttribute('aria-expanded','false');
        const fold=add(body,'div','');fold.className='file-fold';fold.inert=true;
        const inner=add(fold,'div','');
        button.onclick=()=>{
          const open=button.getAttribute('aria-expanded')!=='true';
          if(open&&!inner.childElementCount)for(const e of [...cases.values()].sort((a,b)=>a.line-b.line)){
            const link=add(inner,'a',e.case.replace(path.slice(0,-3).replaceAll('/','.')+'.','')+' · L'+e.line);
            link.href='https://github.com/vllm-project/vllm-ascend/blob/'+d.commit+'/'+path+'#L'+e.line;link.target='_blank';
            add(inner,'pre',e.chain.join(' → '));
          }
          fold.inert=!open;button.setAttribute('aria-expanded',String(open));fold.classList.toggle('expanded',open)
        };
      }
    }
    if(!wide.matches){host.showModal();close.focus({preventScroll:true})}
  };
}
