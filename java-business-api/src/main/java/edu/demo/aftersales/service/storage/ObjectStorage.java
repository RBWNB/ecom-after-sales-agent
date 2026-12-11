package edu.demo.aftersales.service.storage;

import java.io.IOException;
import java.nio.file.Path;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/10
 * @Description 存取私有对象。业务调用方负责路径、读权限和对象生命周期。
 */
public interface ObjectStorage extends AutoCloseable {
    static ObjectStorage open(String driver, String bucket, String region, String root) {
        return switch (driver) {
            case "oss" -> new OssObjectStorage(bucket, region);
            case "local" -> new LocalObjectStorage(Path.of(root).toAbsolutePath().normalize());
            default -> throw new IllegalArgumentException("图片存储方式无效");
        };
    }

    void put(String key, byte[] bytes, String contentType) throws IOException;
    byte[] read(String key, int limit) throws IOException;
    void delete(String key) throws IOException;
    @Override
    default void close() throws Exception {}
}
