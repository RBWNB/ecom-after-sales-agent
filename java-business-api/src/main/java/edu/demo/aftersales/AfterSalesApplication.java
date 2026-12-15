package edu.demo.aftersales;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 售后模拟系统的 Spring Boot 启动入口。
 */
@SpringBootApplication
public class AfterSalesApplication {
    public static void main(String[] args) {
        SpringApplication.run(AfterSalesApplication.class, args);
        printStartupSuccess();
    }

    /**
     * Spring Boot 启动流程正常返回后输出成功提示；启动失败时 run 会抛出异常，不会执行到这里。
     */
    private static void printStartupSuccess() {
        System.out.println("""
                ==========================================
                  售后模拟系统启动成功
                ==========================================
                """);
    }
}
