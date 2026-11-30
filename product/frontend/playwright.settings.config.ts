import {defineConfig} from '@playwright/test'
import base from './playwright.m08draft.config'
export default defineConfig({...base,testMatch:['settings.spec.ts']})
