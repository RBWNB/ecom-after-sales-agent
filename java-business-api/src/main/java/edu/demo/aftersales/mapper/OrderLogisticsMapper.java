package edu.demo.aftersales.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.OrderLogistics;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 物流快照数据访问接口，提供退款事务所需的锁行读取。
 */
@Mapper
public interface OrderLogisticsMapper extends BaseMapper<OrderLogistics> {
    @Select("SELECT * FROM order_logistics WHERE order_id = #{orderId} FOR UPDATE")
    OrderLogistics selectByOrderIdForUpdate(@Param("orderId") String orderId);
}
