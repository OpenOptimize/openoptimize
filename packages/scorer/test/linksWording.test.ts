// Words to try writing for a page the draft has none of the words of. Every title here is made up.
import { describe, expect, it } from 'vitest'
import { casingOf, wordingsIn } from '../src/links/wording.ts'

const none = casingOf([])
const first = (title: string, site: string[] = []) => wordingsIn(title, casingOf(site))[0] ?? null

describe('words to try writing', () => {
  it.each([
    ['Kiln Drying and Timber Grading', 'kiln drying'],
    ['Timber Grades', 'timber grades'],
    ['Print Pinterest Boards for Your Kitchen', 'print Pinterest boards'],
    ['The Complete Guide to Rye Flour', 'rye flour'],
    ["A Beginner's Guide to Sourdough Starters", 'sourdough starters'],
    ['How to Clean Your Gutters', 'clean your gutters'],
    ['What Is Stone Milling', 'stone milling'],
    ['7 Gutter Guard Myths', 'gutter guard myths'],
    ['Seven Steps for Milling Rye Flour with a Stone Mill', 'milling rye flour'],
    ['Best Leaf Blowers 2027', 'best leaf blowers'],
    ['Leaf Blowers for Big Gardens in 2027', 'leaf blowers'],
    ['3 Phase Power', '3 phase power'],
    ['Cost of Living in Perth for Families', 'cost of living'],
    ['Plumber in Newcastle', 'plumber in Newcastle'],
    ['Water Tanks That Last for Decades', 'water tanks'],
    ['DIY Gutter Guard Kit', 'DIY gutter guard kit'],
    ['Google Sheets Formulas for Shop Tills', 'Google Sheets formulas'],
    ["Sydney's Best Bakeries", "Sydney's best bakeries"],
    ['Carpet and Upholstery Cleaning in Fremantle', 'carpet and upholstery cleaning'],
    ['Pros and Cons of Timber Decking', 'timber decking'],
    ['Water Saving Showerheads Reviewed and Compared', 'water saving showerheads'],
    ['Compost or Mulch for Clay Soil', 'compost or mulch'],
    ['Buy Firewood in Hobart With Free Delivery', 'buy firewood'],
    ['Water Tanks for People Who Live on Farms', 'water tanks'],
    ['Eco-Friendly Cleaning Products', 'eco-friendly cleaning products'],
    ['T-Shirt Printing', 'T-shirt printing'],
    ['Wi-Fi Boosters', 'Wi-Fi boosters'],
    ['Cheap iPhone Repairs', 'cheap iPhone repairs'],
    ['Cleaning out Your Garage', 'cleaning out your garage'],
    ['Two Factor Authentication', 'two factor authentication'],
    ['2 Way Radios for Boats', '2 way radios'],
    ['8 Ball Pool Tables', '8 ball pool tables'],
    ['5 Axis CNC Machines', '5 axis CNC machines'],
    ['All About Rye Flour', 'rye flour'],
    ['IT Support Sydney', 'IT support Sydney'],
    ['US Visa Photos', 'US visa photos'],
    ['Breton Stripe Tops', 'breton stripe tops'],
    ['ROOF REPAIRS', 'roof repairs'],
    ['Bread with Vitamin C', 'bread with vitamin C'],
    ['U Shaped Kitchens', 'U shaped kitchens'],
    ['Quick SEO Wins', 'quick SEO wins'],
    ['500 Gram Rye Flour', '500 gram rye flour'],
  ])('%s', (title, words) => {
    expect(first(title)).toBe(words)
  })

  it.each([
    'Commercial Kitchen Exhaust Hood Cleaning', 'stoneground rye flour jar oven shelf', 'Do Gutter Guards Work', 'Why Your Gutters Overflow', 'Gutters', 'Frequently Asked Questions',
    'In Ground Swimming Pools for Small Backyards', 'Under Sink Water Filter Installation', 'On Site Welding and Fabrication', 'Over 50s Travel Insurance for Cruises',
    'Step by Step Sourdough Bread Recipe', 'Made to Measure Curtains and Blinds', 'Work from Home Jobs in Perth and Hobart', 'Door to Door Airport Shuttle',
    'Best Ride On Mowers for Large Lawns', 'Custom Walk In Wardrobes for Small Homes', 'Used Car Trade In Offers in Sydney', 'Best Work From Home Jobs in Australia',
    'How to Prevent Paint From Peeling in Bathrooms', 'Common Mistakes When Buying Solar Panels', 'Important Questions Before You Buy Solar Panels',
    'Stainless Steel and Glass Balustrades', 'Small Business and Startup Loans', 'Work Health and Safety Policy', 'How to Get Your Baby to Sleep Through the Night',
    'How to Convert Word to PDF in Seconds', 'Expert Advice for New Parents', 'Tips for First Home Buyers', 'Best All in One Printers for Small Business', 'Coming Soon',
    'Council Closes Library', 'First House in Street Gets Solar',
    'Rye Flour vs Wheat Flour', 'Substitutes for Rye Flour in Baking', 'Baking Bread Without Yeast or Sugar at Home', 'What Are Solar Panels Made of', 'Add to Cart', 'Privacy Policy', 'Terms and Conditions',
    'Turn Old Jeans Into a Bag', 'Meet the Team', 'Before and After Kitchen Photos', 'Water Dripping From the Ceiling', 'You Can Bake Without an Oven', 'How Much Rye Flour Do You Need', 'The Complete Guide', 'Top 10 Tips', '', '   ', '2027', 'Rye “Dark” Flour',
  ])('nothing for "%s"', (title) => {
    expect(wordingsIn(title, none)).toEqual([])
  })

  it('keeps the capital of a word the site writes with one mid-sentence', () => {
    expect(first('Choosing a Zincalux Colour')).toBe('choosing a zincalux colour')
    expect(first('Choosing a Zincalux Colour', ['Why we fit Zincalux on every roof'])).toBe('choosing a Zincalux colour')
    expect(first('Choosing a Zincalux Colour', ['Why We Fit Zincalux on Every Roof'])).toBe('choosing a zincalux colour')
  })

  it('learns nothing from a title whose only small letter starts a product name', () => {
    expect(first('Fast Laptop Repairs', ['Cheap iPhone Repairs'])).toBe('fast laptop repairs')
  })

  it('takes capitals in a title that has few of them as names', () => {
    expect(first('Rye flour from Dunmarra')).toBe('rye flour from Dunmarra')
    expect(first('Stone mills of Dunmarra')).toBe('stone mills of Dunmarra')
  })

  it('gives what a title is about and never who or what it is for', () => {
    expect(wordingsIn('Dog Beds for Small Homes and Large Yards', none)).toEqual(['dog beds'])
    expect(wordingsIn('Kiln Drying and Timber Grading', none)).toEqual(['kiln drying', 'timber grading'])
  })

  it('learns no name from a business name', () => {
    expect(first('Plumbing Repairs and Drain Cleaning', ['What our customers say about Bright Plumbing'])).toBe('plumbing repairs')
  })
})
