/* eslint-disable @typescript-eslint/no-require-imports */
const nextJest = require("next/jest");

const createJestConfig = nextJest({ dir: "./" });

/** @type {import('jest').Config} */
const config = {
  testEnvironment: "jsdom",
  setupFilesAfterEnv: ["<rootDir>/jest.setup.ts"],
  testPathIgnorePatterns: ["<rootDir>/node_modules/", "<rootDir>/.next/"],
  modulePathIgnorePatterns: ["<rootDir>/.next/"],
  moduleNameMapper: {
    // Map lucide-react to a manual mock so ESM icons don't break jest
    "^lucide-react$": "<rootDir>/__mocks__/lucide-react.js",
    "^@/(.*)$": "<rootDir>/$1",
  },
  // Jest's default (numCPUs - 1) spins up too many parallel workers in the
  // dev container, which also runs the rest of the stack (backend, celery,
  // postgres, redis, rabbitmq) concurrently — under that contention,
  // individual tests that normally finish in well under a second can miss
  // the default 5s timeout purely from CPU starvation, not a real hang
  // (confirmed: the flaky tests pass in ~200-700ms each in isolation).
  // Capping workers and giving a bit more timeout headroom fixes the
  // flakiness without masking genuine hangs.
  maxWorkers: "50%",
  testTimeout: 10000,
};

module.exports = createJestConfig(config);
