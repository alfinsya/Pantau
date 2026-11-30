import {defineConfig} from '@playwright/test'
import base from './playwright.m08draft.config'
export default defineConfig({...base,testMatch:['geographic_tiles.spec.ts'],timeout:60000})
