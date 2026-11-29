import { writeFileSync } from 'node:fs'

export default class TrialRunReporter {
  onTestRunEnd(testModules, unhandledErrors, reason) {
    writeFileSync(process.env.PROMISE_TRIAL_RUN_SUMMARY, JSON.stringify({
      moduleCount: testModules.length,
      unhandledCount: unhandledErrors.length,
      reason,
    }))
  }
}
