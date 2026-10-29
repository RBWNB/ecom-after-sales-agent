package edu.demo.aftersales.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.OrderLogisticsEntity;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

@Mapper
public interface OrderLogisticsMapper extends BaseMapper<OrderLogisticsEntity> {
    @Select("SELECT * FROM order_logistics WHERE order_id = #{orderId} FOR UPDATE")
    OrderLogisticsEntity selectByOrderIdForUpdate(@Param("orderId") String orderId);
}
