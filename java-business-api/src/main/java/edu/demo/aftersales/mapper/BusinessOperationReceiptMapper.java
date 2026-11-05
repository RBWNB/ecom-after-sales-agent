package edu.demo.aftersales.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.BusinessOperationReceipt;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 按客户、操作类型及原键读取已提交的业务操作回执。
 */
@Mapper
public interface BusinessOperationReceiptMapper extends BaseMapper<BusinessOperationReceipt> {
    @Select("SELECT * FROM business_operation_receipt WHERE customer_id = #{customer} "
            + "AND operation_type = #{operation} AND idempotency_key = #{key}")
    BusinessOperationReceipt find(@Param("customer") String customer, @Param("operation") String operation,
                                  @Param("key") String key);
}
