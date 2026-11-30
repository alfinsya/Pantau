import {defineConfig} from '@playwright/test'
import m03 from './playwright.m03.config'
export default defineConfig({...m03,testMatch:['m05.spec.ts','m05_behavior.spec.ts']})
