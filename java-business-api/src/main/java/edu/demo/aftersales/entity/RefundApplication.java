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
 * @Description 模拟退款申请实体，记录业务端核定金额、预检关联和幂等信息。
 */
@TableName("refund_application")
public class RefundApplication {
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
