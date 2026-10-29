package edu.demo.aftersales.entity;

import java.math.BigDecimal;
import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

@TableName("sales_order")
public class SalesOrderEntity {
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
