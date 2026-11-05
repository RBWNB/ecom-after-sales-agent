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
 * @date 2026/11/05
 * @Description 保留复用工单时追加的本轮诉求及结构化事实，独立于原快照和状态历史。
 */
@TableName(value = "ticket_supplement", autoResultMap = true)
public class TicketSupplement {
    @TableId(value = "supplement_id", type = IdType.INPUT)
    public String supplementId;
    public String ticketId;
    public String turnId;
    public String idempotencyKey;
    public String customerGoal;
    public String issueType;
    @TableField(value = "context_snapshot", jdbcType = JdbcType.VARCHAR, typeHandler = StringTypeHandler.class)
    public String contextSnapshot;
    public LocalDateTime createdAt;
}
