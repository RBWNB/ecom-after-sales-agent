package edu.demo.aftersales.entity;

import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

@TableName("order_logistics")
public class OrderLogisticsEntity {
    @TableId(value = "order_id", type = IdType.INPUT)
    public String orderId;
    public String carrierName;
    public String trackingNo;
    public String logisticsStatus;
    public LocalDateTime lastEventAt;
    public String lastEventSummary;
    public LocalDateTime updatedAt;
}
