import {defineConfig} from '@playwright/test'
import base from './playwright.m08draft.config'
export default defineConfig({...base,testMatch:['geographic_sentiment.spec.ts'],timeout:120000})
