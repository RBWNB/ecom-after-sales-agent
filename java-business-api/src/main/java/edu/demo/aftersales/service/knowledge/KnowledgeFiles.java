package edu.demo.aftersales.service.knowledge;

import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.attribute.PosixFilePermissions;
import java.util.UUID;
import java.io.IOException;
import org.springframework.stereotype.Component;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 以服务生成的私有存储键独占保存原件，不接受文件名或外部路径寻址。
 */
@Component
public class KnowledgeFiles {
    private final KnowledgeSettings settings;
    public KnowledgeFiles(KnowledgeSettings settings) { this.settings=settings; }
    public String save(byte[] data) {
        if (data.length==0 || data.length>settings.maxBytes) throw new IllegalArgumentException("文件体积超限");
        try {
            Files.createDirectories(settings.storage);
            if (Files.isSymbolicLink(settings.storage)) throw new IOException("symlink");
            Files.setPosixFilePermissions(settings.storage, PosixFilePermissions.fromString("rwx------"));
            String key=UUID.randomUUID()+".bin";
            Path path=resolve(key);
            Files.createFile(path, PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rw-------")));
            Files.write(path,data);
            return key;
        } catch (IOException failure) { throw new java.io.UncheckedIOException("原件存储不可用",failure); }
    }
    public byte[] read(String key) {
        try {
            Path path=resolve(key);
            if (!Files.isRegularFile(path,LinkOption.NOFOLLOW_LINKS) || Files.size(path)>settings.maxBytes)
                throw new IOException("invalid file");
            return Files.readAllBytes(path);
        } catch (IOException failure) { throw new java.io.UncheckedIOException("原件暂不可读",failure); }
    }
    private Path resolve(String key) {
        if (key==null || !key.matches("[a-f0-9-]{36}\\.bin")) throw new IllegalArgumentException("无效存储键");
        return settings.storage.resolve(key);
    }
}
