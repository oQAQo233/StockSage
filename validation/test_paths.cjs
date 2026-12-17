const assert=require("node:assert/strict");
const paths=require("../stocksage/web/paths.js");
const edge=(a,b,kind="claim")=>({a,b,kind});
const rows=[edge("News","A","mention"),edge("News","B","mention"),
  edge("Media","A","source"),edge("Media","B","source"),
  edge("A","C"),edge("D","C"),edge("B","D","event")];
const found=paths(rows,"A","B",4,false);
assert.deepEqual(found.map(p=>p.ids),[["A","News","B"],["A","C","D","B"]]);
assert.equal(found[0].steps[0].a,"News");
assert.equal(paths(rows,"A","B",2,true).length,0);
assert.equal(paths(rows,"A","B",3,true).length,1);
assert.equal(paths(rows,"A","A",4,false).length,0);
assert.equal(paths(rows,"A","missing",4,false).length,0);
assert.equal(paths(Array.from({length:8},()=>edge("A","B")),"A","B",4,false).length,6);
