'use strict'
// Costs are relative penalties, not provider prices. Equal losses favor the current setting.
function compareRoutes(rows,current,penalty){
  function evaluate(at){
    let missed=0,extra=0
    for(const [score,label] of rows){
      if(score<at/100 && label===1)missed++
      if(score>=at/100 && label===0)extra++
    }
    return {at,missed,extra,loss:penalty*missed+extra}
  }
  const selected=evaluate(current)
  let best=selected
  for(let i=1;i<=99;i++){
    const option=evaluate(i)
    if(option.loss<best.loss || (option.loss===best.loss && Math.abs(i-current)<Math.abs(best.at-current)))best=option
  }
  return {selected,best}
}
if(typeof module!=='undefined')module.exports=compareRoutes
