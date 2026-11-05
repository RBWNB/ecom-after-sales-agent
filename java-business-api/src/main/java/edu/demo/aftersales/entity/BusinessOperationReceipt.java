package edu.demo.aftersales.entity;

import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 记录业务写入的请求摘要与确定回执，支持同键重放及异内容冲突检查。
 */
@TableName("business_operation_receipt")
public class BusinessOperationReceipt {
    @TableId(value = "receipt_id", type = IdType.INPUT)
    public String receiptId;
    public String customerId;
    public String operationType;
    public String idempotencyKey;
    public String requestHash;
    public String resultJson;
    public LocalDateTime createdAt;
}
