package edu.demo.aftersales.service.portal;

import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Base64;

import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.PBEKeySpec;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/01
 * @Description 在阻塞线程上计算和校验带独立随机盐的账号口令摘要。
 */
final class PortalPasswords {
    private static final SecureRandom RANDOM = new SecureRandom();
    private static final int ITERATIONS = 600_000;

    private PortalPasswords() {
    }

    static String encode(String password) {
        byte[] salt = new byte[16];
        RANDOM.nextBytes(salt);
        return Base64.getEncoder().encodeToString(salt) + "$"
                + Base64.getEncoder().encodeToString(derive(password, salt));
    }

    static boolean matches(String password, String encoded) {
        String[] parts = encoded.split("\\$", 2);
        if (parts.length != 2) {
            return false;
        }
        Base64.Decoder decoder = Base64.getDecoder();
        return MessageDigest.isEqual(derive(password, decoder.decode(parts[0])), decoder.decode(parts[1]));
    }

    private static byte[] derive(String password, byte[] salt) {
        PBEKeySpec spec = new PBEKeySpec(password.toCharArray(), salt, ITERATIONS, 256);
        try {
            return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).getEncoded();
        } catch (GeneralSecurityException exception) {
            throw new IllegalStateException("账号口令摘要不可用", exception);
        } finally {
            spec.clearPassword();
        }
    }
}
