package edu.demo.aftersales.entity;

import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 工单状态历史实体，记录状态流转、操作人及备注。
 */
@TableName("ticket_status_history")
public class TicketStatusHistory {
    @TableId(value = "history_id", type = IdType.INPUT)
    public String historyId;
    public String ticketId;
    public String fromStatus;
    public String toStatus;
    public String actorType;
    public String actorId;
    public String remark;
    public LocalDateTime createdAt;
}
