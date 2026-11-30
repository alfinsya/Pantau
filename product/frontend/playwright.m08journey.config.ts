import {defineConfig} from '@playwright/test'
import base from './playwright.m08draft.config'
export default defineConfig({...base,testMatch:['m08_journey.spec.ts']})
