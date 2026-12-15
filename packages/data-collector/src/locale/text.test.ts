import { readFileSync, readdirSync } from 'fs'
import { join, relative, sep } from 'path'
import { Translator, MISSING_TRANSLATION } from '@eyra/feldspar'
import TextBundle from '@eyra/feldspar'
import { DEFAULT_UI_LOCALE } from './policy'
import { resolveAll, resolveFlatText, resolveText } from './text'

// App.tsx hands the fork's default locale to ScriptHostComponent, which calls
// Translator.setDefaultLocale before anything renders. Mirror that wiring here
// so these tests see the same fallback chain as the running app.
beforeAll(() => {
  Translator.setDefaultLocale(DEFAULT_UI_LOCALE)
})

describe('resolveText', () => {
  it('passes strings through unchanged', () => {
    expect(resolveText('already text', 'nl')).toBe('already text')
  })

  it('resolves a nested translatable for an exact locale hit', () => {
    const text = { translations: { en: 'Delete', nl: 'Verwijder' } }
    expect(resolveText(text, 'nl')).toBe('Verwijder')
  })

  it('falls back to the default locale (nl) when the locale is missing', () => {
    const text = { translations: { en: 'Delete', nl: 'Verwijder' } }
    expect(resolveText(text, 'de')).toBe('Verwijder')
  })

  it('falls back to the first available translation when nl is missing too', () => {
    const text = { translations: { en: 'Delete' } }
    expect(resolveText(text, 'de')).toBe('Delete')
  })

  it('resolves a TextBundle string table', () => {
    const bundle = new TextBundle().add('en', 'Search').add('nl', 'Zoeken')
    expect(resolveText(bundle, 'nl')).toBe('Zoeken')
    expect(resolveText(bundle, 'it')).toBe('Zoeken')
  })

  it('treats an empty translation as a deliberate hit, not a miss', () => {
    const text = { translations: { en: 'Note', nl: '' } }
    expect(resolveText(text, 'nl')).toBe('')
  })

  it('returns the sentinel for an empty translations map', () => {
    expect(resolveText({ translations: {} }, 'en')).toBe(MISSING_TRANSLATION)
  })

  it.each([
    ['a number', 42],
    ['null', null],
    ['undefined', undefined],
    ['an empty object', {}],
    ['an array', ['en', 'nl']],
    ['a non-object translations field', { translations: 'oops' }],
    ['a null translations field', { translations: null }]
  ])('returns the sentinel for %s without throwing', (_label, junk) => {
    expect(() => resolveText(junk, 'en')).not.toThrow()
    expect(resolveText(junk, 'en')).toBe(MISSING_TRANSLATION)
  })

  it('uses the shared feldspar sentinel', () => {
    expect(MISSING_TRANSLATION).toBe('?text?')
  })
})

describe('resolveFlatText', () => {
  it('resolves a flat config record for an exact locale hit', () => {
    expect(resolveFlatText({ en: 'a', nl: 'b' }, 'nl')).toBe('b')
  })

  it('falls back to the default locale (nl) for an unlisted locale', () => {
    expect(resolveFlatText({ en: 'a', nl: 'b' }, 'de')).toBe('b')
  })

  it('falls back to the first available entry when nl is missing', () => {
    expect(resolveFlatText({ en: 'a', it: 'c' }, 'de')).toBe('a')
  })

  it('passes strings through unchanged (config labels may be plain strings)', () => {
    expect(resolveFlatText('Timestamp', 'nl')).toBe('Timestamp')
  })

  it('treats an empty entry as a deliberate hit', () => {
    expect(resolveFlatText({ en: 'a', nl: '' }, 'nl')).toBe('')
  })

  it.each([
    ['a number', 42],
    ['null', null],
    ['undefined', undefined],
    ['an empty record', {}]
  ])('returns the sentinel for %s without throwing', (_label, junk) => {
    expect(() => resolveFlatText(junk, 'en')).not.toThrow()
    expect(resolveFlatText(junk, 'en')).toBe(MISSING_TRANSLATION)
  })
})

describe('resolveAll', () => {
  it('maps every key of a string table', () => {
    const translations = {
      delete: new TextBundle().add('en', 'Delete').add('nl', 'Verwijder'),
      undo: new TextBundle().add('en', 'Undo').add('nl', 'Herstel')
    }
    expect(resolveAll(translations, 'nl')).toEqual({ delete: 'Verwijder', undo: 'Herstel' })
    expect(resolveAll(translations, 'de')).toEqual({ delete: 'Verwijder', undo: 'Herstel' })
  })

  it('keeps every key even when a value is junk', () => {
    expect(resolveAll({ good: 'ok', bad: 42 }, 'en')).toEqual({
      good: 'ok',
      bad: MISSING_TRANSLATION
    })
  })

  it('returns an empty record for an empty table', () => {
    expect(resolveAll({}, 'en')).toEqual({})
  })

  it.each([
    ['null', null],
    ['undefined', undefined],
    ['a string', 'not a table'],
    ['a number', 42],
    ['an array', ['en', 'nl']]
  ])('returns an empty record for %s without throwing', (_label, junk) => {
    expect(() => resolveAll(junk, 'en')).not.toThrow()
    expect(resolveAll(junk, 'en')).toEqual({})
  })
})

describe('component Dutch register', () => {
  // Every participant-facing Dutch string in src/components is informal
  // (je/jouw): the study's participants are sixteen. Mirrors
  // packages/python/tests/test_nl_register.py.
  const COMPONENTS_ROOT = join(__dirname, '../components')
  // Not this study's participant copy: only the e2etest_multifile platform
  // uses PayloadFiles, so the multi-file prompt is unreachable here.
  const ALLOWLIST = new Set<string>(['components/file_input_multiple/file_input_multiple.tsx'])
  const NL_STRING = /(?:'nl'\s*,\s*|"nl"\s*,\s*|\bnl:\s*)(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")/g
  const FORMAL = /\b(u|uw|alstublieft)\b/i

  function walk (dir: string): string[] {
    const out: string[] = []
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const full = join(dir, entry.name)
      if (entry.isDirectory()) {
        out.push(...walk(full))
      } else if (/\.(tsx|ts)$/.test(entry.name) && !entry.name.includes('.test.')) {
        out.push(full)
      }
    }
    return out
  }

  it('has no formal Dutch in participant-facing copy', () => {
    const offenders: string[] = []
    let scanned = 0
    for (const filePath of walk(COMPONENTS_ROOT)) {
      const relPath = 'components/' + relative(COMPONENTS_ROOT, filePath).split(sep).join('/')
      if (ALLOWLIST.has(relPath)) continue
      scanned++
      const text = readFileSync(filePath, 'utf8')
      let match
      while ((match = NL_STRING.exec(text)) !== null) {
        const nl = match[1] ?? match[2] ?? ''
        if (FORMAL.test(nl)) {
          offenders.push(`${relPath}: ${nl.slice(0, 60)}`)
        }
      }
    }
    expect(scanned).toBeGreaterThan(0)
    expect(offenders).toEqual([])
  })
})
