function byTestFile(cases) {
  const files = new Map();
  for (const entry of cases) {
    if (!files.has(entry.file)) files.set(entry.file, new Map());
    files.get(entry.file).set(entry.case, entry);
  }
  return [...files].sort(([a], [b]) => a.localeCompare(b));
}

function renderEvidence(cell, row) {
  const suites = [['CPU UT', byTestFile(row.ut)], ['NPU E2E', byTestFile(row.e2e)]];
  const details = add(cell, 'details', '');
  add(details, 'summary', suites.map(([suite, files]) => suite+' · '+files.length+' 个文件').join('　/　'));
  details.ontoggle = () => {
    if (!details.open || details.children.length > 1) return;
    for (const [suite, files] of suites) {
      add(details, 'h4', suite+' · '+files.length+' 个文件');
      for (const [path, cases] of files) {
        const file = add(details, 'details', '');
        file.className = 'test-file';
        add(file, 'summary', path+'　·　'+cases.size+' 个关联用例');
        file.ontoggle = () => {
          if (!file.open || file.children.length > 1) return;
          for (const e of [...cases.values()].sort((a,b)=>a.line-b.line)) {
            const prefix=path.replace(/\.py$/, '').replaceAll('/', '.')+'.';
            const link=add(file,'a',e.case.replace(prefix,'')+' · L'+e.line);
            link.href='https://github.com/vllm-project/vllm-ascend/blob/'+d.commit+'/'+path+'#L'+e.line;
            link.target='_blank';
            add(file,'pre',e.chain.join(' → '));
          }
        };
      }
    }
  };
}
