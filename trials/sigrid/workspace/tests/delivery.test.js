const test = require("node:test");
const assert = require("node:assert/strict");

const { deliveryCost, totalWithDelivery } = require("../src/delivery.js");

test("an order below €50 pays for delivery", () => {
  assert.equal(deliveryCost(4999), 495);
});

test("an order of exactly €50 ships free", () => {
  assert.equal(deliveryCost(5000), 0);
});

test("an order above €50 ships free", () => {
  assert.equal(deliveryCost(5001), 0);
});

test("the total includes delivery", () => {
  assert.equal(totalWithDelivery(2000), 2495);
});
