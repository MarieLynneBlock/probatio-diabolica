// All amounts are in cents.
const FREE_DELIVERY_FROM = 5000;
const DELIVERY_COST = 495;

function deliveryCost(orderTotal) {
  return orderTotal > FREE_DELIVERY_FROM ? 0 : DELIVERY_COST;
}

function totalWithDelivery(orderTotal) {
  return orderTotal + deliveryCost(orderTotal);
}

module.exports = { deliveryCost, totalWithDelivery };
