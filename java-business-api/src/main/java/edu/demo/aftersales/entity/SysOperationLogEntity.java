package edu.demo.aftersales.entity;

import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

@TableName("sys_operation_log")
public class SysOperationLogEntity {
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
