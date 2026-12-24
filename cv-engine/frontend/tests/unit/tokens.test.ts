import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

// A1 地基测试（UI 对齐 07_WEBSITE）：token 采样值与字体本地化。
// 只读文件文本做断言，不进 DOM —— 快且稳；页面级视觉由 e2e 截图对比兜底。
const frontendRoot = resolve(import.meta.dirname, '../..')
const tokensCss = readFileSync(`${frontendRoot}/src/styles/tokens.css`, 'utf8')
const indexHtml = readFileSync(`${frontendRoot}/index.html`, 'utf8')
const styleCss = readFileSync(`${frontendRoot}/src/style.css`, 'utf8')

describe('A1 design tokens（07_WEBSITE 采样值）', () => {
  it('页面底色与主按钮绿来自参考站采样', () => {
    expect(tokensCss).toContain('--color-page: #f7f3ec')
    expect(tokensCss).toContain('--color-primary: #4a6650')
  })

  it('新增页脚深绿（桌/移）与砖红 token', () => {
    expect(tokensCss).toContain('--color-footer: #4b654f')
    expect(tokensCss).toContain('--color-footer-mobile: #586c57')
    expect(tokensCss).toContain('--color-brick: #9b4a3c')
  })

  it('标题衬线为系统栈 Iowan Old Style（不再依赖 CDN 字体）', () => {
    expect(tokensCss).toContain("--font-serif: 'Iowan Old Style'")
  })
})

describe('A1 字体本地化（去 Google Fonts CDN）', () => {
  it('index.html 不引用 fonts.googleapis.com / fonts.gstatic.com', () => {
    expect(indexHtml).not.toContain('fonts.googleapis.com')
    expect(indexHtml).not.toContain('fonts.gstatic.com')
  })

  it('style.css 不再 @import Google Fonts', () => {
    expect(styleCss).not.toContain('fonts.googleapis.com')
    expect(styleCss).not.toContain('fonts.gstatic.com')
  })
})
