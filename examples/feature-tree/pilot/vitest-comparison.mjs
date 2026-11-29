import { appendFileSync } from 'node:fs'

export function compare(line, assertion, matcher, args) {
  let prototype = Object.getPrototypeOf(assertion)
  while (prototype && !Object.hasOwn(prototype, 'assert')) prototype = Object.getPrototypeOf(prototype)
  const descriptor = prototype && Object.getOwnPropertyDescriptor(prototype, 'assert')
  const flags = assertion.__flags
  if (typeof descriptor?.value !== 'function' || !flags) return matcher.apply(assertion, args)
  // Chai copies enumerable flags when a matcher creates a chained Assertion.
  // Assertions created by a getter, helper or custom equality tester have no flag.
  const flag = `${process.env.PROMISE_TRIAL_RUN}:${line}`
  flags[flag] = true
  let compared = false
  let mismatch
  const write = (status, failure) => appendFileSync(process.env.PROMISE_TRIAL_TRACE,
    JSON.stringify({ line, status, failure }) + '\n')

  Object.defineProperty(prototype, 'assert', {
    ...descriptor,
    value(...values) {
      if (this.__flags?.[flag] !== true) return descriptor.value.apply(this, values)
      try {
        const result = descriptor.value.apply(this, values)
        compared = true
        return result
      } catch (error) {
        if (error?.name === 'AssertionError' && Object.hasOwn(error, 'actual')
          && Object.hasOwn(error, 'expected') && Boolean(values[0]) === Boolean(this.__flags.negate)
          && Object.is(error.expected, values[3])
          && Object.is(error.actual, values.length >= 5 ? values[4] : this.__flags.object)) mismatch = error
        throw error
      }
    },
  })

  try {
    const result = matcher.apply(assertion, args)
    if (compared) write('passed')
    return result
  } catch (error) {
    if (error !== mismatch || mismatch === undefined) throw error
    write('failed', String(error.message))
    throw new Error(`${process.env.PROMISE_TRIAL_RUN}:${line}`, { cause: error })
  } finally {
    Object.defineProperty(prototype, 'assert', descriptor)
    delete flags[flag]
  }
}
