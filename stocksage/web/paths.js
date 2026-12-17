"use strict";

// Walk both ways for discovery. Each step retains its original direction and evidence.
function companyPaths(rows, start, end, depth, excludeMentions) {
  if(!start||!end||start===end) return [];
  const adjacency=new Map();
  for(const edge of rows){
    if(edge.kind==="source"|| (excludeMentions&&edge.kind==="mention")) continue;
    for(const id of [edge.a,edge.b]){
      if(!adjacency.has(id)) adjacency.set(id,[]);
      adjacency.get(id).push(edge);
    }
  }
  // Reverse distances prune branches that cannot reach the target within the budget.
  const distance=new Map([[end,0]]), queue=[end];
  for(const id of queue){
    if(distance.get(id)>=depth) continue;
    for(const edge of adjacency.get(id)||[]){
      const next=edge.a===id?edge.b:edge.a;
      if(distance.has(next)) continue;
      distance.set(next,distance.get(id)+1);
      queue.push(next);
    }
  }
  const results=[], ids=[start], steps=[];
  function walk(id,left){
    if(results.length>=6||!distance.has(id)||distance.get(id)>left) return;
    if(id===end){
      if(!left) results.push({ids:[...ids],steps:[...steps]});
      return;
    }
    for(const edge of adjacency.get(id)||[]){
      const next=edge.a===id?edge.b:edge.a;
      if(ids.includes(next)) continue;
      ids.push(next);steps.push(edge);
      walk(next,left-1);
      steps.pop();ids.pop();
    }
  }
  for(let limit=1;limit<=depth&&results.length<6;limit++) walk(start,limit);
  return results;
}

if(typeof module!=="undefined") module.exports=companyPaths;
