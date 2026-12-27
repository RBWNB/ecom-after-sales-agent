import test from 'node:test'
import assert from 'node:assert/strict'
import {coverage,instant,groupProducts,couponState} from '../src/customer/services/ledger.js'

test('签收日跨闰年按日历年计算，到期后剩余天数归零',()=>{
  const o={signed:'2024-02-29 10:00:00'}
  const end=instant('2025-02-28T10:00:00Z')
  assert.equal(coverage(o,end-86400000).days,1)
  assert.equal(coverage(o,end+1).days,0)
  assert.equal(coverage({}).days,null)
})

test('只折叠同店同规格的商品，保留每笔订单',()=>{
  const rows=['甲','甲','乙','乙'].map((shop,i)=>({product:{shop,name:'杯',variant:i===3?'白':'绿'},id:i}))
  assert.deepEqual(groupProducts(rows).map(group=>group.map(o=>o.id)),[[0,1],[2],[3]])
})

test('领券后仍核对退款状态、有效期和核销状态',()=>{
  const row={coupon:'sample',valid_coupon:true,coupon_end:'2100-01-01 10:00:00'}
  assert.equal(couponState(row),'可使用')
  assert.equal(couponState({...row,state:'review'}),'退款审核中')
  assert.equal(couponState({...row,used_coupon:true}),'已使用')
  assert.equal(couponState({...row,coupon_end:'2020-01-01 00:00:00'}),'已过期')
})
