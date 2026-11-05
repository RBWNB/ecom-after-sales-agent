package edu.demo.aftersales.entity;

import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableField;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import org.apache.ibatis.type.JdbcType;
import org.apache.ibatis.type.StringTypeHandler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 售后工单实体，保存客户诉求、处理状态及交接上下文快照。
 */
@TableName(value = "service_ticket", autoResultMap = true)
public class ServiceTicket {
    @TableId(value = "ticket_id", type = IdType.INPUT)
    public String ticketId;
    public String customerId;
    public String orderId;
    public String issueType;
    public String priority;
    public String status;
    public String customerGoal;
    // 带schema_version的JSON交接快照；对外展示由业务服务投影。
    @TableField(value = "context_snapshot", jdbcType = JdbcType.VARCHAR, typeHandler = StringTypeHandler.class)
    public String contextSnapshot;
    public String idempotencyKey;
    public String requestHash;
    public String agentThreadId;
    public String matterId;
    public String previousTicketId;
    public LocalDateTime createdAt;
    public LocalDateTime updatedAt;
}
