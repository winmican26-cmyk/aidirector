const { chromium } = require('playwright');
const path = require('path');

(async () => {
    console.log("Starting browser...");
    const browser = await chromium.launch({ headless: true });
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();
    const artifactPath = path.resolve('../artifacts');

    try {
        console.log("Navigating to exports page...");
        await page.goto('http://localhost:3005/jobs/job_06db7b6b/exports', { waitUntil: 'networkidle' });
        await page.waitForTimeout(2000);

        console.log("Taking before_credits screenshot");
        await page.screenshot({ path: path.join(artifactPath, 'before_credits.png') });
        
        console.log("Looking for Download button...");
        const downloadBtns = await page.$$('button[title="Download"]');
        if (downloadBtns.length > 0) {
            console.log("Found download buttons, clicking the first one");
            await downloadBtns[0].click();
            await page.waitForTimeout(3000); // Give it time to deduct
            
            console.log("Taking after_credits screenshot");
            await page.screenshot({ path: path.join(artifactPath, 'after_credits.png') });
        } else {
            console.log("Download button not found! Trying Selected Export");
            const selectBtn = await page.$$('button:has-text("Export")');
            if (selectBtn.length > 0) {
                await selectBtn[0].click();
                await page.waitForTimeout(3000);
                await page.screenshot({ path: path.join(artifactPath, 'after_credits.png') });
            }
        }
    } catch (err) {
        console.error("Error during playwright run:", err);
    } finally {
        await browser.close();
        console.log("Done");
    }
})();
