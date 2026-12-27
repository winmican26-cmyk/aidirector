const { chromium } = require('playwright');
const path = require('path');

(async () => {
    const browser = await chromium.launch({ headless: true });
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();
    const artifactPath = path.resolve('../artifacts');

    try {
        console.log("Navigating to Review page...");
        await page.goto('http://localhost:3005/jobs/job_06db7b6b/review', { waitUntil: 'networkidle' });
        await page.waitForTimeout(2000);

        // the long form clips have candidate keys like 'long_form_v1' or 'long-form'. Click it in the grid.
        // It might automatically select it, or we can look for it
        const longFormClips = await page.$$('text="long_form"');
        if (longFormClips.length > 0) {
            console.log("Clicking long form clip");
            await longFormClips[0].click();
            await page.waitForTimeout(1000);
        }

        console.log("Looking for variant toggle...");
        // Wait for variant toggle to be visible
        try {
            await page.waitForSelector('data-testid=variant-toggle-balanced', { timeout: 5000 });
            console.log("Variant toggle found!");
            
            // Take screenshot of variant
            await page.screenshot({ path: path.join(artifactPath, 'variant_toggle.png') });
        } catch(e) {
            console.log("Toggle not found yet.");
            await page.screenshot({ path: path.join(artifactPath, 'variant_toggle_missing.png') });
        }
    } catch (err) {
        console.error(err);
    } finally {
        await browser.close();
    }
})();
