package edu.demo.aftersales.entity;

import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

@TableName("ticket_status_history")
public class TicketStatusHistoryEntity {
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
