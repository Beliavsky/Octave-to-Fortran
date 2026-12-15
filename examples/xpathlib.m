% two added directories define functions of the same names: a function that adds one
% directory calls its files, and those files call their neighbours there
1;
function use_a()
  addpath('xpathlib_a');
  disp(pval())
  h = @pval; disp(h())
  rmpath('xpathlib_a');
end
function use_b()
  addpath('xpathlib_b');
  disp(pval())
  rmpath('xpathlib_b');
end
use_a();
use_b();
