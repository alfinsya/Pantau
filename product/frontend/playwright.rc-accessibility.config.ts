import {defineConfig} from '@playwright/test'
import base from './playwright.m08draft.config'
export default defineConfig({...base,testMatch:['rc_accessibility.spec.ts'],timeout:600000})
