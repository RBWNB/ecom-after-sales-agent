package edu.demo.aftersales.entity;

import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 保存会话内工单事项的可信归属、初始诉求和当前工单指针，供写入事务锁定。
 */
@TableName("ticket_matter")
public class TicketMatter {
    @TableId(value = "matter_id", type = IdType.INPUT)
    public String matterId;
    public String customerId;
    public String agentThreadId;
    public String orderId;
    public String originalGoal;
    public String currentTicketId;
    public LocalDateTime createdAt;
}
