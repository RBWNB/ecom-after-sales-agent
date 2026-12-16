package edu.demo.aftersales;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * @author FlnyXx
 * @version 2.0
 * @date 2026/10/29
 * @Description 售后模拟系统的 Spring Boot 启动入口。
 */
@SpringBootApplication
public class AfterSalesApplication {

    public static void main(String[] args) throws Throwable {
        long startTime = System.currentTimeMillis();
        try {
            SpringApplication.run(AfterSalesApplication.class, args);
        } catch (Throwable ex) {
            printStartupFailure();
            throw ex;
        }
        printStartupSuccess(System.currentTimeMillis() - startTime);
    }

    /**
     * 若控制台出现乱码，请把 IDEA / 终端编码调整为 UTF-8。
     */
    private static void printStartupSuccess(long costMillis) {
        System.out.println("""
                
                ╔══════════════════════════════════════════════════════════════════╗
                ║   ﾟ+｡:.ﾟヽ(*´∀`)ﾉﾟ.:｡+ﾟ   系统后端 · 启动成功！   ﾟ+｡:.ﾟヽ(*´∀`)ﾉﾟ.:｡+ﾟ ║ 
                ╚══════════════════════════════════════════════════════════════════╝
                
                   (｡･∀･)ﾉﾞ   服务已就绪，随时待命～
                   ( >ᴗ<)      欢迎回来，主人！
                   (๑•̀ㅂ•́)و✧  售后模拟流程已上线，请开始你的表演～
                   ( ˘ ³˘)♥   累了记得多喝热水，别卷了
                
                ────────────────────────────────────────────────────────────
                   ⏱  启动耗时：%d ms
                   ✦  版本号　：2.0
                   ✦  作者　　：FlnyXx
                ────────────────────────────────────────────────────────────
                
                   ( ・ω・)つ━☆・*。   祝你好运，别出 bug 哦～
                
                ════════════════════════════════════════════════════════════
                """.formatted(costMillis));
    }

    private static void printStartupFailure() {
        System.out.println("""
                
                ╔══════════════════════════════════════════════════════════╗
                ║        (╯°□°）╯︵ ┻━┻    启动失败，桌子都掀了！               ║
                ╚══════════════════════════════════════════════════════════╝
                
                   (；´д｀)ゞ   系统没能站起来……
                   (´;ω;`)     别灰心，翻翻上面的异常栈，排查完再来一次！
                   (ง •̀_•́)ง   相信你，下一次一定行！
                
                ════════════════════════════════════════════════════════════
                """);
    }

}