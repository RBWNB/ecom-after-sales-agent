package edu.demo.aftersales.service.storage;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/11
 * @Description 在指定私有目录原子保存与有界读取对象。
 */
public record LocalObjectStorage(Path root) implements ObjectStorage {
    private Path resolve(String key) throws IOException {
        Path path = root.resolve(key).normalize();
        if (!path.startsWith(root) || path.equals(root)) throw new IOException("对象路径无效");
        return path;
    }

    @Override
    public void put(String key, byte[] bytes, String type) throws IOException {
        Path file = resolve(key);
        Files.createDirectories(file.getParent());
        Path temp = Files.createTempFile(file.getParent(), ".upload-", ".part");
        try {
            Files.write(temp, bytes);
            Files.move(temp, file, java.nio.file.StandardCopyOption.ATOMIC_MOVE,
                    java.nio.file.StandardCopyOption.REPLACE_EXISTING);
        } finally {
            Files.deleteIfExists(temp);
        }
    }

    @Override
    public byte[] read(String key, int limit) throws IOException {
        try (var stream = Files.newInputStream(resolve(key))) {
            byte[] result = stream.readNBytes(limit + 1);
            if (result.length > limit) throw new IOException("对象超过读取上限");
            return result;
        }
    }

    @Override
    public void delete(String key) throws IOException {
        Files.deleteIfExists(resolve(key));
    }
}
