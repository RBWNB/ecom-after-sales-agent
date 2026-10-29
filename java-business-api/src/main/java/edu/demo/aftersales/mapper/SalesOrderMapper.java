package edu.demo.aftersales.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.SalesOrderEntity;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

@Mapper
public interface SalesOrderMapper extends BaseMapper<SalesOrderEntity> {
    @Select("SELECT * FROM sales_order WHERE order_id = #{orderId} AND customer_id = #{customerId}")
    SalesOrderEntity selectOwnedOrder(@Param("orderId") String orderId, @Param("customerId") String customerId);

    @Select("SELECT * FROM sales_order WHERE order_id = #{orderId} AND customer_id = #{customerId} FOR UPDATE")
    SalesOrderEntity selectOwnedOrderForUpdate(@Param("orderId") String orderId, @Param("customerId") String customerId);
}
