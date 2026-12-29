const assert=require('node:assert/strict'),compare=require('./tradeoff')
const rows=[[.4,1],[.55,0],[.35,0]]
assert.deepEqual(compare(rows,50,5).selected,{at:50,missed:1,extra:1,loss:6})
assert.deepEqual(compare(rows,50,5).best,{at:40,missed:0,extra:1,loss:1})
assert.equal(compare(rows,50,.5).best.at,56)
assert.equal(compare(rows,40,1).best.at,40)
