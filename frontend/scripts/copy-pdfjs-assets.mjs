/**
 * 把 pdf.js 的字符映射表（cmaps）与标准字体（standard_fonts）复制到 public/pdfjs。
 *
 * 为什么需要：pdf.js 在渲染时按 URL 去请求这些文件（cMapUrl / standardFontDataUrl），
 * 不是 import 进来的，所以必须作为静态资源原样发布，不能交给 Vite 打包（打包会加 hash）。
 * 又因为它们是 pdfjs-dist 的附属数据、不属于业务代码，按规范不提交进仓库，
 * 改由 npm install 后的 postinstall 自动同步，保证 clone 下来直接能跑。
 */
import { cpSync, existsSync, mkdirSync, rmSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = join(root, 'node_modules', 'pdfjs-dist')
const target = join(root, 'public', 'pdfjs')
const dirs = ['cmaps', 'standard_fonts']

if (!existsSync(source)) {
  // 只装了生产依赖、或脚本被单独调用时，跳过而不是报错中断安装
  console.log('[pdfjs] 未找到 pdfjs-dist，跳过资源同步')
  process.exit(0)
}

mkdirSync(target, { recursive: true })

for (const dir of dirs) {
  const from = join(source, dir)
  const to = join(target, dir)

  if (!existsSync(from)) {
    console.warn(`[pdfjs] pdfjs-dist 缺少 ${dir}，跳过`)
    continue
  }

  // 先删再拷：升级 pdfjs-dist 后，已下线的旧 cmap 不会残留在 public 里
  rmSync(to, { recursive: true, force: true })
  cpSync(from, to, { recursive: true })
  console.log(`[pdfjs] ${dir} -> public/pdfjs/${dir}`)
}
