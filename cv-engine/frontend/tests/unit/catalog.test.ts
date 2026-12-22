import { describe, expect, it } from 'vitest'
import { formatDuration, remainingMinutes, toMediaUrl } from '../../src/services/catalog'

describe('toMediaUrl', () => {
  it('passes through absolute and empty URLs', () => {
    expect(toMediaUrl(null)).toBe('')
    expect(toMediaUrl('')).toBe('')
    expect(toMediaUrl('https://cdn.example.com/a.mp4')).toBe('https://cdn.example.com/a.mp4')
  })

  it('only /api/-prefixed root links get the business-api proxy prefix', () => {
    // KNOWN ISSUE KI-1 (docstring vs behaviour): the function only prefixes
    // links that already start with /api/ — a bare root-relative '/media/...'
    // passes through unchanged, and an already-prefixed '/business-api/...'
    // would get a SECOND prefix. No live impact found (e2e zero-404 covers
    // the seeded catalogue), pinned here until the helper is revisited.
    expect(toMediaUrl('/media/x.mp4')).toBe('/media/x.mp4')
    expect(toMediaUrl('/api/v1/y.mp3')).toBe('/business-api/api/v1/y.mp3')
  })

  it('behaviour pins for prefixed and foreign-relative links', () => {
    expect(toMediaUrl('/business-api/media/x.mp4')).toBe('/business-api/business-api/media/x.mp4') // KI-1
    expect(toMediaUrl('media/relative.mp4')).toBe('media/relative.mp4')
  })
})

describe('formatDuration', () => {
  it.each([
    [0, '0:00'],
    [200, '3:20'],
    [-5, '0:00'],
    [59.6, '1:00'], // rounds first
    [3661, '61:01'], // minutes are not capped at 60
  ])('%d -> %j', (seconds, expected) => {
    expect(formatDuration(seconds)).toBe(expected)
  })
})

describe('remainingMinutes', () => {
  it('rounds up and never goes negative', () => {
    expect(remainingMinutes(0)).toBe(0)
    expect(remainingMinutes(61)).toBe(2)
    expect(remainingMinutes(60)).toBe(1)
    expect(remainingMinutes(-30)).toBe(0)
  })
})
