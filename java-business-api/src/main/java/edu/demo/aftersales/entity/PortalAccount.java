package edu.demo.aftersales.entity;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/01
 * @Description 后台登录账号的可信身份，区分角色、关联客户及使旧会话失效的代次。
 */
public record PortalAccount(String id, String username, String displayName, String role,
                            String customerId, boolean enabled, String sessionGeneration) {
    public String loginId() {
        return id + "/" + sessionGeneration;
    }
}
