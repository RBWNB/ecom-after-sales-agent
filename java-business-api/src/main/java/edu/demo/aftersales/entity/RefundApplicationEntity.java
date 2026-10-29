package edu.demo.aftersales.entity;

import java.math.BigDecimal;
import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

@TableName("refund_application")
public class RefundApplicationEntity {
    @TableId(value = "refund_id", type = IdType.INPUT)
    public String refundId;
    public String previewId;
    public String customerId;
    public String orderId;
    public String reason;
    public String notes;
    public BigDecimal amount;
    public String applicationStatus;
    public String idempotencyKey;
    public String requestHash;
    public String agentThreadId;
    public LocalDateTime createdAt;
    public LocalDateTime updatedAt;
}
