function varargout = axis (varargin)
  % stand-in for reference runs of octave-to-fortran: draws nothing
  varargout = cell (1, nargout);
  for k = 1:nargout
    varargout{k} = [0 1 0 1];
  end
end
