import { describe, expect, it } from 'vitest'
import { isWeakPassword } from '../../src/utils/passwordRules'

// Mirrors the backend rule (minna-core admin_users.validate_password_strength):
// at least 8 chars with at least one letter and one digit.
describe('isWeakPassword', () => {
  it.each([
    ['', true],
    ['short1a', true], // < 8 chars
    ['allletters123', false],
    ['12345678', true], // no letter
    ['abcdefgh', true], // no digit
    ['abc12345', false],
  ])('%j -> %j', (password, expected) => {
    expect(isWeakPassword(password)).toBe(expected)
  })
})
