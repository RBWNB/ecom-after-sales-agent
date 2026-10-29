package edu.demo.aftersales.entity;

import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableField;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import org.apache.ibatis.type.JdbcType;
import org.apache.ibatis.type.StringTypeHandler;

@TableName(value = "service_ticket", autoResultMap = true)
public class ServiceTicketEntity {
    @TableId(value = "ticket_id", type = IdType.INPUT)
    public String ticketId;
    public String customerId;
    public String orderId;
    public String issueType;
    public String priority;
    public String status;
    public String customerGoal;
    @TableField(value = "context_snapshot", jdbcType = JdbcType.VARCHAR, typeHandler = StringTypeHandler.class)
    public String contextSnapshot;
    public String idempotencyKey;
    public String requestHash;
    public String agentThreadId;
    public LocalDateTime createdAt;
    public LocalDateTime updatedAt;
}
