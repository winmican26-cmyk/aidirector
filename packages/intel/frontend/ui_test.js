const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

(async () => {
    console.log("Starting browser...");
    const browser = await chromium.launch({ headless: true });
    
    // Create artifacts directory if it doesn't exist to store screenshots for user
    const artifactPath = path.resolve('../artifacts');
    if (!fs.existsSync(artifactPath)) {
        fs.mkdirSync(artifactPath);
    }

    const context = await browser.newContext({
        viewport: { width: 1280, height: 800 }
    });
    const page = await context.newPage();

    let step = 1;
    const log = (msg) => console.log(`[${step++}] ${msg}`);

    try {
        log("Testing Upload limits");
        await page.goto('http://localhost:3005/upload', { waitUntil: 'networkidle' });

        const fileInput = await page.$('input[type="file"]');
        if (fileInput) {
            log("Testing soft limit (assuming it triggers after Start Processing)");
            await fileInput.setInputFiles('../soft_limit.mp4');
            
            // On the UI, there's a React state. It does not trigger warning until API returns 2xx with warnings!
            const submitBtn = await page.$('button >> text="Start Processing"');
            await submitBtn.click();
            
            // Wait for max 10 seconds for the warning
            try {
                await page.waitForTimeout(5000); 
                await page.screenshot({ path: path.join(artifactPath, 'upload_warning.png') });
            } catch(e) { }

            log("Reloading for hard limit");
            await page.goto('http://localhost:3005/upload', { waitUntil: 'networkidle' });
            
            const fileInput2 = await page.$('input[type="file"]');
            await fileInput2.setInputFiles('../hard_limit.mp4'); // this exceeds max limit in config
            // The UI immediately rejects if it's over 2GB, but we reduced it to 50MB in API.
            // Oh wait! The UI has hardcoded MAX_SIZE = 2 * 1024 * 1024 * 1024.
            // So the frontend won't block 50MB! It will pass to the backend, which will block it!
            const submitBtn2 = await page.$('button >> text="Start Processing"');
            await submitBtn2.click();
            
            await page.waitForTimeout(4000);
            await page.screenshot({ path: path.join(artifactPath, 'upload_rejection.png') });
        } else {
            log("File input still not found");
        }

        // Preview checks
        log("Navigating to completed job...");
        await page.goto('http://localhost:3005/jobs/job_06db7b6b', { waitUntil: 'networkidle' });
        await page.waitForTimeout(2000);

        log("Taking preview screenshot");
        await page.screenshot({ path: path.join(artifactPath, 'preview_trust_layer.png'), fullPage: true });

        // Variants
        // Let's click "high_impact" if it exists
        const tabs = await page.$$('text="High Impact"'); 
        if (tabs.length > 0) {
            await tabs[0].click();
            await page.waitForTimeout(1000);
            await page.screenshot({ path: path.join(artifactPath, 'variant_toggle.png') });
        }

        // Short billing check
        await page.screenshot({ path: path.join(artifactPath, 'before_credits.png') });
        const downloadBtn = await page.$('button >> text="Download"');
        if (downloadBtn) {
            await downloadBtn.click();
            await page.waitForTimeout(3000); // give time for credit deduction api
            await page.screenshot({ path: path.join(artifactPath, 'after_credits.png') });
        }
        
        log("Tests finished.");

    } catch (err) {
        console.error("Error during playwright run:", err);
    } finally {
        await browser.close();
    }
})();
