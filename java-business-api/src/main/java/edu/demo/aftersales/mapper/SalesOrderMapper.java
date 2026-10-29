package edu.demo.aftersales.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.SalesOrder;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 订单数据访问接口，按客户校验归属并提供事务锁行读取。
 */
@Mapper
public interface SalesOrderMapper extends BaseMapper<SalesOrder> {
    @Select("SELECT * FROM sales_order WHERE order_id = #{orderId} AND customer_id = #{customerId}")
    SalesOrder selectOwnedOrder(@Param("orderId") String orderId, @Param("customerId") String customerId);

    @Select("SELECT * FROM sales_order WHERE order_id = #{orderId} AND customer_id = #{customerId} FOR UPDATE")
    SalesOrder selectOwnedOrderForUpdate(@Param("orderId") String orderId, @Param("customerId") String customerId);
}
