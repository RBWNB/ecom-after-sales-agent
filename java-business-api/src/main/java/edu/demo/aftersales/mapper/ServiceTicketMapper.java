package edu.demo.aftersales.mapper;

import java.time.LocalDateTime;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.ServiceTicketEntity;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

@Mapper
public interface ServiceTicketMapper extends BaseMapper<ServiceTicketEntity> {
    @Select("SELECT * FROM service_ticket WHERE customer_id = #{customerId} AND idempotency_key = #{key} FOR UPDATE")
    ServiceTicketEntity selectByCustomerAndKeyForUpdate(@Param("customerId") String customerId,
                                                        @Param("key") String key);

    @Select("SELECT * FROM service_ticket WHERE ticket_id = #{ticketId} FOR UPDATE")
    ServiceTicketEntity selectByIdForUpdate(@Param("ticketId") String ticketId);

    @Update("UPDATE service_ticket SET status = #{nextStatus}, updated_at = #{updatedAt} "
            + "WHERE ticket_id = #{ticketId} AND status = #{expectedStatus}")
    int advanceStatus(@Param("ticketId") String ticketId, @Param("expectedStatus") String expectedStatus,
                      @Param("nextStatus") String nextStatus, @Param("updatedAt") LocalDateTime updatedAt);
}
