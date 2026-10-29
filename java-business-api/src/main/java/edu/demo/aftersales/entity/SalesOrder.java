package edu.demo.aftersales.entity;

import java.math.BigDecimal;
import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 销售订单实体，提供订单归属、商品摘要及实付金额等业务事实。
 */
@TableName("sales_order")
public class SalesOrder {
    @TableId(value = "order_id", type = IdType.INPUT)
    public String orderId;
    public String customerId;
    public String itemName;
    public BigDecimal paidAmount;
    public String orderStatus;
    public LocalDateTime paidAt;
    public LocalDateTime createdAt;
    public LocalDateTime updatedAt;
}
