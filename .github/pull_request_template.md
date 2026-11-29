## Description of Changes
Briefly describe the purpose and scope of this Pull Request.

## Related Issues
Closes #(issue number)

## Type of Change
- [ ] Bug fix (non-breaking change which fixes an issue)
- [ ] New feature (non-breaking change which adds functionality)
- [ ] Breaking change (fix or feature that would cause existing functionality to not work as expected)
- [ ] Performance / Low-RAM tuning optimization
- [ ] Documentation update

## Verification & Testing
Please verify that you have tested your changes:
- [ ] Local unit test suite passes: `python -m unittest discover -s tests -v` (79/79 OK)
- [ ] Shell scripts pass syntax check: `sh -n` / `bash -n`
- [ ] Verified on hardware target (FiiO SR11 Ingenic X2000 MIPS) or verified fail-safe
- [ ] No `eval` introduced into CGI or shell handlers
- [ ] No hardcoded private infrastructure IPs committed
