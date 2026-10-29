package edu.demo.aftersales.mapper;

import java.time.LocalDateTime;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.ServiceTicket;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 工单数据访问接口，提供幂等/锁行查询和带预期状态的流转更新。
 */
@Mapper
public interface ServiceTicketMapper extends BaseMapper<ServiceTicket> {
    @Select("SELECT * FROM service_ticket WHERE customer_id = #{customerId} AND idempotency_key = #{key} FOR UPDATE")
    ServiceTicket selectByCustomerAndKeyForUpdate(@Param("customerId") String customerId,
                                                        @Param("key") String key);

    @Select("SELECT * FROM service_ticket WHERE ticket_id = #{ticketId} FOR UPDATE")
    ServiceTicket selectByIdForUpdate(@Param("ticketId") String ticketId);

    @Update("UPDATE service_ticket SET status = #{nextStatus}, updated_at = #{updatedAt} "
            + "WHERE ticket_id = #{ticketId} AND status = #{expectedStatus}")
    int advanceStatus(@Param("ticketId") String ticketId, @Param("expectedStatus") String expectedStatus,
                      @Param("nextStatus") String nextStatus, @Param("updatedAt") LocalDateTime updatedAt);
}
