package edu.demo.aftersales.entity;

import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 订单当前物流快照实体，记录最新物流状态及最后事件。
 */
@TableName("order_logistics")
public class OrderLogistics {
    @TableId(value = "order_id", type = IdType.INPUT)
    public String orderId;
    public String carrierName;
    public String trackingNo;
    public String logisticsStatus;
    public LocalDateTime lastEventAt;
    public String lastEventSummary;
    public LocalDateTime updatedAt;
}
