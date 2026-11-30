import { defineConfig } from '@playwright/test'
import m03 from './playwright.m03.config'

export default defineConfig({...m03,testMatch:['m02.spec.ts','m03.spec.ts','m04.spec.ts']})
