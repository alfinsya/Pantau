import {defineConfig} from '@playwright/test'
import base from './playwright.m08draft.config'
export default defineConfig({...base,testMatch:['sentiment_demo.spec.ts'],timeout:120000})
