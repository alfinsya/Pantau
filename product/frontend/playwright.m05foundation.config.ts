import {defineConfig} from '@playwright/test'
import m03 from './playwright.m03.config'
process.env.PANTAU_TEST_ACCESS_CODE='TEST_ONLY_BROWSER_ACCESS_owner'
export default defineConfig({...m03,testMatch:['foundation.spec.ts']})
