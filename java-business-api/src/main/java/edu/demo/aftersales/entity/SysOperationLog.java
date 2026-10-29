package edu.demo.aftersales.entity;

import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 业务操作审计实体，记录操作对象、执行结果及安全失败摘要。
 */
@TableName("sys_operation_log")
public class SysOperationLog {
    @TableId(value = "id", type = IdType.INPUT)
    public String id;
    public String customerId;
    public String operationType;
    public String bizType;
    public String bizId;
    public String result;
    public String requestId;
    public String agentThreadId;
    public String failCode;
    public String failReason;
    public String ipAddress;
    public LocalDateTime createdAt;
}
