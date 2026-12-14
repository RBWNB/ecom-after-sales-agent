// 模拟里程只用于展示。允许的状态转换和签收资格由 Java 核验。
export const shippingPercent = {
  NOT_SHIPPED: 0, IN_TRANSIT: 35, STALLED: 35, OUT_FOR_DELIVERY: 80, ARRIVED: 100, DELIVERED: 100,
}
