const assert=require("node:assert/strict");
const {aligned,common,series}=require("../stocksage/web/compare.js");
const dates=aligned([{bars:[["a",99],["b",10],["c",11],["d",12]]},
  {bars:[["d",10],["b",20],["e",17]]}]);
assert.deepEqual(dates.map(d=>d.date),["b","d"]);
assert.deepEqual(series(dates,false)[0].values,[10,20]);
assert.deepEqual(series(dates.slice(1),true)[0].values,[0,0]);
assert.equal(series(dates,true)[1].values[0].toFixed(2),"20.00");
assert.equal(series(dates,true)[1].values[1],-50);
assert.deepEqual(aligned([{bars:[["a",0]]},{bars:[["a",11]]}]),[]);
assert.deepEqual(aligned([]),[]);
const graph={nodes:["e","n","s","dup"].map(id=>({id})),edges:[]};
function edge(a,b,kind="claim"){ graph.edges.push({a,b,kind}); }
edge("stock:A","e");edge("e","stock:B");edge("stock:A","e");
edge("dup","stock:A");edge("dup","stock:A");
for(const c of ["A","B","C"]){
  edge("n","stock:"+c,"mention");edge("s","stock:"+c,"source");
}
const hits=common(graph,["A","B","C"],false);
assert.deepEqual(hits.map(h=>h.id),["n","e"]);
assert.equal(hits[1].members.size,2);
assert.equal(hits[1].members.get("stock:A").length,2);
assert.deepEqual(common(graph,["A","B","C"],true).map(h=>h.id),["n"]);
assert.deepEqual(common(graph,["A"],false),[]);
